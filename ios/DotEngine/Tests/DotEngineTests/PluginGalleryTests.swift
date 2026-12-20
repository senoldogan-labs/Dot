import Foundation
import XCTest

@testable import DotEngine

final class PluginGalleryTests: XCTestCase {
    /// Item 3614: a payload from a daemon older than the gallery's wider fields still decodes, and leaves them empty.
    func testAnOldGalleryPayloadStillDecodes() throws {
        let raw = #"""
        {"plugins":[{"id":"reports","name":"Reports","does":"Writes reports","repository":"team/reports","commit":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","state":"available","revertible":false}],
         "others":[{"name":"local","description":null,"servers":1,"own":true}]}
        """#
        let gallery: InstalledPlugins = try JSONDecoder().decode(InstalledPlugins.self, from: Data(raw.utf8))
        let plugin = try XCTUnwrap(gallery.plugins.first)
        XCTAssertEqual(plugin.installSource, "team/reports @ aaaaaaa")
        XCTAssertEqual(plugin.pinnedSource, "team/reports @ aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
        XCTAssertNil(plugin.publisher)
        XCTAssertNil(plugin.official)
        XCTAssertNil(plugin.category)
        XCTAssertNil(plugin.skills)
        XCTAssertNil(plugin.licence)
        XCTAssertNil(plugin.featured)
        XCTAssertNil(plugin.stars)
        XCTAssertNil(plugin.added)
        XCTAssertNil(plugin.logo)
        XCTAssertNil(plugin.homepage)
        XCTAssertNil(plugin.installedCommit)
        XCTAssertNil(plugin.scouted)
        XCTAssertFalse(plugin.isFeatured, "an older daemon features no plugin")
        XCTAssertEqual(gallery.others.first?.servers, 1)
        XCTAssertEqual(gallery.others.first?.own, true)
    }

    func testEveryFieldOfTheGalleryDecodes() throws {
        let raw = #"""
        {"plugins":[{"id":"notes","name":"Notes","publisher":"Acme","official":true,"category":"product",
          "does":"Organizes notes","skills":["write-notes","search-notes"],"licence":"MIT","featured":true,
          "stars":1200,"added":"2026-11-02","logo":"notes","repository":"acme/notes",
          "commit":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","homepage":"https://github.com/acme/notes/tree/bbbbbbb",
          "state":"updated","installed_commit":"cccccccccccccccccccccccccccccccccccccccc","revertible":true,"scouted":true}],
         "others":[]}
        """#
        let gallery: InstalledPlugins = try JSONDecoder().decode(InstalledPlugins.self, from: Data(raw.utf8))
        let plugin = try XCTUnwrap(gallery.plugins.first)
        XCTAssertEqual(plugin.publisher, "Acme")
        XCTAssertEqual(plugin.official, true)
        XCTAssertEqual(plugin.category, "product")
        XCTAssertEqual(plugin.skills, ["write-notes", "search-notes"])
        XCTAssertEqual(plugin.licence, "MIT")
        XCTAssertEqual(plugin.featured, true)
        XCTAssertEqual(plugin.stars, 1200)
        XCTAssertEqual(plugin.added, "2026-11-02")
        XCTAssertEqual(plugin.logo, "notes")
        XCTAssertEqual(plugin.repository, "acme/notes")
        XCTAssertEqual(plugin.commit, "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb")
        XCTAssertEqual(plugin.homepage, "https://github.com/acme/notes/tree/bbbbbbb")
        XCTAssertEqual(plugin.installedCommit, "cccccccccccccccccccccccccccccccccccccccc")
        XCTAssertEqual(plugin.revertible, true)
        XCTAssertEqual(plugin.scouted, true)
    }

    /// Item 3614: the search folds as the web's `foldSearch` does, so Turkish dotted and dotless i match their plain
    /// forms and accents do not matter.
    func testFoldSearchFoldsCaseAccentsAndTheTurkishI() {
        for (text, folded) in [
            ("İstanbul", "istanbul"),
            ("ISTANBUL", "istanbul"),
            ("Işık", "isik"),
            ("IŞIK", "isik"),
            ("Şişli", "sisli"),
            ("Ağaç", "agac"),
            ("Straße", "strasse"),
            ("  Notlar  ", "notlar"),
        ] {
            XCTAssertEqual(foldSearch(text), folded, text)
        }
    }

    func testSearchMatchesThePluginsWordsAndTheCategoryLabel() throws {
        let plugins: [GalleryPlugin] = [
            try row("seker", "Şeker", does: "Tatlı tarifler"),
            try row("isik", "Işık", does: "Renk seçer", publisher: "İstanbul Atölyesi"),
            try row("agac", "Ağaç", does: "Budama", category: "development", skills: ["ağaç-budama"]),
            try row("notes", "Notes", does: "Writes notes"),
        ]
        let labels: [String: String] = ["development": "Geliştirme"]
        XCTAssertEqual(galleryPlugins(plugins, filter: .all, order: .popular, query: "seker", categoryLabels: [:]).map(\.id), ["seker"])
        XCTAssertEqual(galleryPlugins(plugins, filter: .all, order: .popular, query: "ŞEKER", categoryLabels: [:]).map(\.id), ["seker"])
        XCTAssertEqual(galleryPlugins(plugins, filter: .all, order: .popular, query: "tatli", categoryLabels: [:]).map(\.id), ["seker"])
        XCTAssertEqual(galleryPlugins(plugins, filter: .all, order: .popular, query: "istanbul", categoryLabels: [:]).map(\.id), ["isik"])
        XCTAssertEqual(galleryPlugins(plugins, filter: .all, order: .popular, query: "renk", categoryLabels: [:]).map(\.id), ["isik"])
        XCTAssertEqual(galleryPlugins(plugins, filter: .all, order: .popular, query: "agac", categoryLabels: [:]).map(\.id), ["agac"])
        XCTAssertEqual(galleryPlugins(plugins, filter: .all, order: .popular, query: "budama", categoryLabels: [:]).map(\.id), ["agac"])
        XCTAssertEqual(galleryPlugins(plugins, filter: .all, order: .popular, query: "notes", categoryLabels: [:]).map(\.id), ["notes"])
        XCTAssertEqual(galleryPlugins(plugins, filter: .all, order: .popular, query: "gelistirme", categoryLabels: labels).map(\.id), ["agac"])
        XCTAssertEqual(galleryPlugins(plugins, filter: .all, order: .popular, query: "development", categoryLabels: [:]).map(\.id), ["agac"])
        XCTAssertTrue(galleryPlugins(plugins, filter: .all, order: .popular, query: "yok", categoryLabels: [:]).isEmpty)
        XCTAssertTrue(galleryPlugins(plugins, filter: .all, order: .popular, query: "   ", categoryLabels: [:]).count == plugins.count, "an empty search lists every plugin")
    }

    func testFiltersFeaturedAndInstalled() throws {
        let plugins: [GalleryPlugin] = [
            try row("a", "Alpha", featured: true, stars: 5, state: "available"),
            try row("b", "Beta", featured: true, stars: 9, state: "installed"),
            try row("c", "Gamma", stars: 7, state: "outdated"),
            try row("d", "Delta", stars: 20, state: "updated"),
            try row("e", "Epsilon", stars: 1, state: "taken"),
            try row("f", "Zeta"),
        ]
        XCTAssertEqual(galleryPlugins(plugins, filter: .all, order: .popular, query: "", categoryLabels: [:]).map(\.id), ["d", "b", "c", "a", "e", "f"])
        XCTAssertEqual(galleryPlugins(plugins, filter: .featured, order: .popular, query: "", categoryLabels: [:]).map(\.id), ["b", "a"], "featured, by stars")
        XCTAssertEqual(galleryPlugins(plugins, filter: .installed, order: .popular, query: "", categoryLabels: [:]).map(\.id), ["d", "b", "c"])
        XCTAssertEqual(galleryPlugins(plugins, filter: .featured, order: .popular, query: "alp", categoryLabels: [:]).map(\.id), ["a"])
        let old: [GalleryPlugin] = [try row("a", "Alpha"), try row("b", "Beta")]
        XCTAssertTrue(galleryPlugins(old, filter: .featured, order: .popular, query: "", categoryLabels: [:]).isEmpty, "an older daemon features no plugin")
    }

    func testOrdersByStarsThenNameAndByNewestThenStars() throws {
        let plugins: [GalleryPlugin] = [
            try row("bravo", "Bravo", stars: 10, added: "2026-01-02"),
            try row("alpha", "Alpha", stars: 10, added: "2026-03-01"),
            try row("charlie", "Charlie", stars: 30, added: "2026-02-01"),
            try row("delta", "Delta", added: "2026-01-02"),
        ]
        XCTAssertEqual(galleryPlugins(plugins, filter: .all, order: .popular, query: "", categoryLabels: [:]).map(\.id), ["charlie", "alpha", "bravo", "delta"])
        XCTAssertEqual(galleryPlugins(plugins, filter: .all, order: .newest, query: "", categoryLabels: [:]).map(\.id), ["alpha", "charlie", "bravo", "delta"])
    }

    func testCountsAndTheOtherPluginsUnderInstalled() throws {
        let plugins: [GalleryPlugin] = [
            try row("a", "Alpha", featured: true, state: "installed"),
            try row("b", "Beta", state: "available"),
            try row("c", "Gamma", featured: true, state: "outdated"),
        ]
        let others: [OtherPlugin] = [try other("notlar", description: "Türkçe notlar"), try other("local-tools")]
        XCTAssertEqual(galleryCounts(plugins: plugins, others: others), GalleryCounts(all: 3, featured: 2, installed: 4))
        XCTAssertEqual(galleryOthers(others, query: "notlar").map(\.name), ["notlar"])
        XCTAssertEqual(galleryOthers(others, query: "turkce").map(\.name), ["notlar"])
        XCTAssertEqual(galleryOthers(others, query: "").map(\.name), ["notlar", "local-tools"])
        XCTAssertTrue(galleryOthers(others, query: "yok").isEmpty)
    }

    private func row(
        _ id: String, _ name: String, does: String = "Does things", publisher: String? = nil, category: String? = nil,
        skills: [String] = [], featured: Bool? = nil, stars: Int? = nil, added: String? = nil, state: String = "available"
    ) throws -> GalleryPlugin {
        var object: [String: Any] = ["id": id, "name": name, "does": does, "state": state, "revertible": false]
        if let publisher { object["publisher"] = publisher }
        if let category { object["category"] = category }
        if !skills.isEmpty { object["skills"] = skills }
        if let featured { object["featured"] = featured }
        if let stars { object["stars"] = stars }
        if let added { object["added"] = added }
        return try JSONDecoder().decode(GalleryPlugin.self, from: JSONSerialization.data(withJSONObject: object, options: [.sortedKeys]))
    }

    private func other(_ name: String, description: String? = nil, own: Bool = true) throws -> OtherPlugin {
        var object: [String: Any] = ["name": name, "servers": 0, "own": own]
        if let description { object["description"] = description }
        return try JSONDecoder().decode(OtherPlugin.self, from: JSONSerialization.data(withJSONObject: object, options: [.sortedKeys]))
    }
}
