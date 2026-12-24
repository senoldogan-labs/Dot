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

/// The line under a Library row: proved gone, unreadable just now, or the shelf and size. Pure.
func libraryRowMeta(_ item: OwnerLibraryItem) -> String {
    if item.missing {
        return String(localized: "This file is no longer available.", comment: "Library: a file the Mac proved is gone")
    }
    if item.unavailable {
        return String(
            localized: "This file could not be read just now.",
            comment: "Library: a file the Mac could not read, without proving it gone")
    }
    let bytes = Int64(item.size).formatted(.byteCount(style: .file))
    let shelf: String = switch item.shelf {
    case "media": String(localized: "Media", comment: "Library filter: pictures, videos and sounds")
    case "links": String(localized: "Links", comment: "Library filter: pages shown in a chat")
    default: String(localized: "Files", comment: "Search chip and section: the files attached to the chats or made by their runs")
    }
    return "\(shelf) · \(bytes)"
}

enum LibrarySort: String, CaseIterable, Identifiable {
    case newest, oldest, name
    var id: String { rawValue }

    var title: String {
        switch self {
        case .newest: String(localized: "Newest", comment: "Library sort: the most recent items first")
        case .oldest: String(localized: "Oldest", comment: "Library sort: the earliest items first")
        case .name: String(localized: "Name", comment: "Library sort: A to Z by the item's name")
        }
    }
}

/// The phone's Library: every chat's media, shown pages and files, filtered and searched on the Mac.
struct LibraryScreen: View {
    let close: () -> Void
    let open: (OwnerLibraryItem) -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.locale) private var locale: Locale
    @State private var shelf = "all"
    @State private var search = ""
    @State private var sort = LibrarySort.newest
    @State private var loadState = LibraryLoad()
    @State private var loading = false
    @State private var failure: SettingsFailure?
    @State private var offline = false
    @State private var problem: String?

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
            Picker(String(localized: "Sort", comment: "Library: how the rows are ordered"), selection: $sort) {
                ForEach(LibrarySort.allCases) { choice in
                    Text(choice.title).tag(choice)
                }
            }
            .pickerStyle(.segmented)
            .padding(.horizontal, Space.gutter)
            .accessibilityIdentifier("library.sort")
            if offline {
                Text(String(localized: "Can't reach your Mac", comment: "Connect apps: no answer from the Mac and nothing to show"))
                    .foregroundStyle(Tone.secondary)
            }
            if let failure {
                FailureBanner(failure: failure, retry: { Task { await load(refresh: true) } })
            }
            ScrollView {
                if sort == .name {
                    ForEach(loadState.listing.items) { item in
                        LibraryRow(item: item, open: open, save: { Task { await save(item) } }, pin: { Task { await pin(item) } })
                    }
                    .padding(.horizontal, Space.gutter)
                } else {
                    ForEach(libraryDateGroups(loadState.listing.items, locale: locale), id: \.0) { day, items in
                        VStack(alignment: .leading, spacing: Space.xs) {
                            Text(verbatim: day).textRole(.footnote).foregroundStyle(Tone.secondary)
                            ForEach(items) { item in
                                LibraryRow(
                                    item: item, open: open, save: { Task { await save(item) } }, pin: { Task { await pin(item) } })
                            }
                        }
                        .padding(.horizontal, Space.gutter)
                    }
                }
                if loading { ProgressView().padding(Space.s) }
                else if loadState.listing.nextBefore != nil {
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
        .onChange(of: sort) { _, _ in Task { await load(refresh: true) } }
        .accessibilityIdentifier("library.screen")
        .alert(String(localized: "The file could not be saved.", comment: "Gallery: saving a file to Saved failed"), isPresented: Binding(
            get: { problem != nil }, set: { if !$0 { problem = nil } }
        )) {
            Button(String(localized: "OK", comment: "Button that dismisses an alert")) { problem = nil }
        } message: { Text(verbatim: problem ?? "") }
    }

    private func load(refresh: Bool = false) async {
        guard let api = model.settingsAPI else {
            offline = true
            return
        }
        let mine = loadState.begin(shelf: shelf, query: search, sort: sort.rawValue)
        loading = true
        defer { if loadState.accepts(mine) { loading = false } }
        do {
            let page = try await api.library(
                shelf: shelf, query: search, before: refresh ? nil : loadState.listing.nextBefore, sort: sort.rawValue)
            guard loadState.accepts(mine) else { return }
            loadState.apply(mine, page: page, refresh: refresh)
            failure = nil
            offline = false
        } catch {
            guard loadState.accepts(mine) else { return }
            let reason = settingsFailure(error)
            offline = reason == .unreachable
            failure = reason
        }
    }

    private func save(_ item: OwnerLibraryItem) async {
        switch await model.write({ api throws(DaemonRequestError) in
            try await api.saveGalleryItem(thread: item.threadId, id: item.id)
        }) {
        case .success: await load(refresh: true)
        case .failure(let why): problem = failureWords(why.failure)
        }
    }

    private func pin(_ item: OwnerLibraryItem) async {
        switch await model.write({ api throws(DaemonRequestError) in
            let saved: SavedOutput
            if let savedId = item.savedId {
                saved = try await api.pinSaved(savedId, pinned: !item.pinned)
            } else {
                let kept = try await api.saveGalleryItem(thread: item.threadId, id: item.id)
                saved = try await api.pinSaved(kept.id, pinned: true)
            }
            return saved
        }) {
        case .success: await load(refresh: true)
        case .failure(let why): problem = failureWords(why.failure)
        }
    }
}

private struct LibraryRow: View {
    let item: OwnerLibraryItem
    let open: (OwnerLibraryItem) -> Void
    let save: () -> Void
    let pin: () -> Void

    var body: some View {
        HStack(spacing: Space.s) {
            Button { open(item) } label: {
                HStack(spacing: Space.s) {
                    Image(systemName: icon).foregroundStyle(Tone.secondary).accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 0) {
                        Text(verbatim: item.name).foregroundStyle(Tone.text)
                        Text(verbatim: libraryRowMeta(item)).textRole(.footnote).foregroundStyle(Tone.secondary)
                    }
                    Spacer()
                }
                .frame(minHeight: Metric.hit)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("library.row")
            .accessibilityLabel(item.name)
            Menu {
                Button(action: save) {
                    AppMenuLabel(
                        item.saved
                            ? String(localized: "Saved", comment: "Settings row and page: the pages the owner saved from a chat")
                            : String(localized: "Save", comment: "Edit sheet toolbar: keeps the edits"),
                        systemImage: "bookmark")
                }
                .disabled(item.saved)
                .accessibilityIdentifier("library.save")
                Button(action: pin) {
                    AppMenuLabel(
                        item.pinned
                            ? String(localized: "Unpin from the top", comment: "Saved: context action that takes the pin off a saved page")
                            : String(localized: "Pin to the top", comment: "Saved: context action that keeps a saved page at the top"),
                        systemImage: item.pinned ? "pin.slash" : "pin")
                }
                .accessibilityIdentifier("library.pin")
            } label: {
                Image(systemName: item.saved ? "bookmark.fill" : "ellipsis")
                    .frame(width: Metric.hit, height: Metric.hit)
            }
            .accessibilityLabel(item.name)
        }
    }

    private var icon: String {
        if item.shelf == "links" { return "link" }
        if item.kind == "image" { return "photo" }
        if item.kind == "video" { return "film" }
        return "doc"
    }
}
