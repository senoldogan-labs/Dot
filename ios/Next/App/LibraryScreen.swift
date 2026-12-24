import DotEngine
import SwiftUI

/// Date-grouped Library rows. Pure.
func libraryDateGroups(_ items: [OwnerLibraryItem], locale: Locale) -> [(String, [OwnerLibraryItem])] {
    var order: [String] = []
    var groups: [String: [OwnerLibraryItem]] = [:]
    for item in items {
        let day = Date(timeIntervalSince1970: item.at).formatted(date: .abbreviated, time: .omitted)
        if groups[day] == nil { order.append(day) }
        groups[day, default: []].append(item)
    }
    _ = locale
    return order.map { ($0, groups[$0] ?? []) }
}

/// The phone's Library: every chat's media, shown pages and files, filtered and searched on the Mac.
struct LibraryScreen: View {
    let close: () -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.locale) private var locale: Locale
    @State private var shelf = "all"
    @State private var search = ""
    @State private var listing = LibraryListing()
    @State private var loading = false
    @State private var failure: SettingsFailure?
    @State private var offline = false

    var body: some View {
        VStack(spacing: Space.s) {
            Picker(String(localized: "Library", comment: "Bot chat menu: the files and pages this bot made"), selection: $shelf) {
                Text(String(localized: "All", comment: "Chat list filter: shows the whole chat list")).tag("all")
                Text(String(localized: "Media", comment: "Library filter: pictures, videos and sounds")).tag("media")
                Text(String(localized: "Links", comment: "Library filter: pages shown in a chat")).tag("links")
                Text(String(localized: "Files", comment: "Search chip and section: the files attached to the chats or made by their runs")).tag("files")
            }
            .pickerStyle(.segmented)
            .padding(.horizontal, Space.gutter)
            if offline {
                Text(String(localized: "Can't reach your Mac", comment: "Connect apps: no answer from the Mac and nothing to show"))
                    .foregroundStyle(Tone.secondary)
            }
            if let failure {
                FailureBanner(failure: failure, retry: { Task { await load(refresh: true) } })
            }
            ScrollView {
                ForEach(libraryDateGroups(listing.items, locale: locale), id: \.0) { day, items in
                    VStack(alignment: .leading, spacing: Space.xs) {
                        Text(verbatim: day).textRole(.footnote).foregroundStyle(Tone.secondary)
                        ForEach(items) { item in
                            LibraryRow(item: item)
                        }
                    }
                    .padding(.horizontal, Space.gutter)
                }
                if loading { ProgressView().padding(Space.s) }
                else if listing.nextBefore != nil {
                    Button { Task { await load() } } label: {
                        AppLabel(String(localized: "Load more", comment: "Gallery: reads another page"), systemImage: "ellipsis", textStyle: .body)
                    }
                    .buttonStyle(SecondaryButtonStyle())
                }
            }
        }
        .searchable(text: $search)
        .inspectorSheet(title: String(localized: "Library", comment: "Bot chat menu: the files and pages this bot made"), close: close)
        .task { await load(refresh: true) }
        .onChange(of: shelf) { _, _ in Task { await load(refresh: true) } }
        .onChange(of: search) { _, _ in Task { await load(refresh: true) } }
        .accessibilityIdentifier("library.screen")
    }

    private func load(refresh: Bool = false) async {
        guard let api = model.settingsAPI else {
            offline = true
            return
        }
        loading = true
        defer { loading = false }
        do {
            let page = try await api.library(shelf: shelf, query: search, before: refresh ? nil : listing.nextBefore)
            if refresh { listing = LibraryListing() }
            listing.append(page)
            failure = nil
            offline = false
        } catch {
            guard let error = error as? DaemonRequestError else {
                failure = .other(String(describing: error))
                return
            }
            let reason = settingsFailure(error)
            offline = reason == .unreachable
            failure = reason
        }
    }
}

private struct LibraryRow: View {
    let item: OwnerLibraryItem

    var body: some View {
        HStack(spacing: Space.s) {
            Image(systemName: icon).foregroundStyle(Tone.secondary).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 0) {
                Text(verbatim: item.name).foregroundStyle(Tone.text)
                Text(verbatim: meta).textRole(.footnote).foregroundStyle(Tone.secondary)
            }
            Spacer()
            if item.pinned {
                Image(systemName: "bookmark.fill").foregroundStyle(Tone.secondary).accessibilityHidden(true)
            }
        }
        .frame(minHeight: Metric.hit)
        .accessibilityIdentifier("library.row")
        .accessibilityLabel(item.name)
    }

    private var icon: String {
        if item.shelf == "links" { return "link" }
        if item.kind == "image" { return "photo" }
        if item.kind == "video" { return "film" }
        return "doc"
    }

    private var meta: String {
        if item.missing {
            return String(localized: "This file is no longer available.", comment: "Library: a file the Mac proved is gone")
        }
        let bytes = Int64(item.size).formatted(.byteCount(style: .file))
        let shelf: String = switch item.shelf {
        case "media": String(localized: "Media", comment: "Library filter: pictures, videos and sounds")
        case "links": String(localized: "Links", comment: "Library filter: pages shown in a chat")
        default: String(localized: "Files", comment: "Search chip and section: the files attached to the chats or made by their runs")
        }
        return "\(shelf) · \(bytes)"
    }
}
