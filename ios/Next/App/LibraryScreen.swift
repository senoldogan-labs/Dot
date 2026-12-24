import DotEngine
import SwiftUI

/// A day of the Library and what was made in it.
struct LibraryDay: Identifiable, Equatable {
    /// The day's first moment.
    let id: Date
    let items: [OwnerLibraryItem]
}

/// `items` under the day each was made, in the order they come. Pure.
func libraryDays(_ items: [OwnerLibraryItem], calendar: Calendar) -> [LibraryDay] {
    var order: [Date] = []
    var days: [Date: [OwnerLibraryItem]] = [:]
    for row in items {
        let day: Date = calendar.startOfDay(for: Date(timeIntervalSince1970: row.item.at))
        if days[day] == nil { order.append(day) }
        days[day, default: []].append(row)
    }
    return order.map { LibraryDay(id: $0, items: days[$0] ?? []) }
}

/// A day's heading: Today, Yesterday, else its date in the app's language. Pure.
func libraryDayTitle(_ day: Date, now: Date, locale: Locale, calendar: Calendar) -> String {
    if calendar.isDate(day, inSameDayAs: now) {
        return String(localized: "Today", comment: "Library: the heading of what was made today")
    }
    if let yesterday = calendar.date(byAdding: .day, value: -1, to: now), calendar.isDate(day, inSameDayAs: yesterday) {
        return String(localized: "Yesterday", comment: "Library: the heading of what was made yesterday")
    }
    var style = Date.FormatStyle(date: .abbreviated, time: .omitted, locale: locale, calendar: calendar)
    style.timeZone = calendar.timeZone
    return day.formatted(style)
}

/// What a row is, for its glyph and for VoiceOver.
enum LibraryKind: Equatable {
    case picture, video, sound, page, file

    var symbol: String {
        switch self {
        case .picture: "photo"
        case .video: "film"
        case .sound: "waveform"
        case .page: "globe"
        case .file: "doc"
        }
    }

    var words: String {
        switch self {
        case .picture: String(localized: "Picture", comment: "Library: VoiceOver names a row's kind")
        case .video: String(localized: "Video", comment: "Library: VoiceOver names a row's kind")
        case .sound: String(localized: "Sound", comment: "Library: VoiceOver names a row's kind")
        case .page: String(localized: "Page", comment: "Library: VoiceOver names a row's kind")
        case .file: String(localized: "File", comment: "Library: VoiceOver names a row's kind")
        }
    }
}

/// The Mac sends a sound as a file on the Media shelf. Pure.
func libraryKind(_ row: OwnerLibraryItem) -> LibraryKind {
    if row.item.source == .page { return .page }
    if row.item.isPhoto { return .picture }
    if row.item.kind == "video" { return .video }
    return row.shelf == .media ? .sound : .file
}

/// What the Mac is asked for.
private struct LibraryAsk: Equatable {
    let shelf: LibraryShelf
    let order: LibraryOrder
    let query: String
}

/// The answer on screen and what it answers.
private struct LibraryShown {
    let ask: LibraryAsk
    let listing: LibraryListing
}

/// Why the last read gave nothing, and what Try again reads after: the same page, or the first one where the Mac refused
/// the place itself, which a Library that changed meanwhile no longer has.
private struct LibraryFailure {
    let reason: SettingsFailure
    let after: LibraryListing
}

/// The phone's Library: every chat's media, shown pages and files, filtered and searched on the Mac.
struct LibraryScreen: View {
    let close: () -> Void
    /// Show in chat: closes the Library and opens the row's chat at its message.
    let show: (OwnerLibraryItem) -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.locale) private var locale: Locale
    @State private var shelf: LibraryShelf = .all
    @State private var order: LibraryOrder = .newest
    @State private var search: String = ""
    @State private var shown: LibraryShown?
    @State private var failure: LibraryFailure?
    @State private var loading: Bool = false
    @State private var reads = PageReads()
    @State private var photo: OwnerLibraryItem?
    @State private var file: OwnerLibraryItem?

    private var title: String { String(localized: "Library", comment: "Bot chat menu: the files and pages this bot made") }

    private var ask: LibraryAsk {
        LibraryAsk(shelf: shelf, order: order, query: search.trimmingCharacters(in: .whitespacesAndNewlines))
    }

    /// The pictures listed, which the full-screen pages swipe through.
    private var pictures: [OwnerLibraryItem] { shown?.listing.items.filter { $0.item.isPhoto } ?? [] }

    var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: Space.groupedGutter) {
                filters
                if let failure {
                    FailureBanner(failure: failure.reason, retry: { Task { await read(ask, after: failure.after) } })
                }
                list
                more
            }
            .padding(.horizontal, Space.gutter)
            .padding(.vertical, Space.s)
            .readableColumn()
        }
        .pullsToRefresh { await read(ask, after: LibraryListing()) }
        .searchable(
            text: $search, placement: .navigationBarDrawer(displayMode: .always),
            prompt: String(localized: "Search by name", comment: "Library: the search field's placeholder"))
        .accessibilityIdentifier("library.screen")
        .toolbar { ToolbarItem(placement: .primaryAction) { sorting } }
        .inspectorSheet(title: title, close: close)
        .task(id: ask) {
            let wanted: LibraryAsk = ask
            // Coming back to the screen keeps the pages already read.
            guard shown?.ask != wanted else { return }
            // A pause after the last key, as the web's search.
            if !wanted.query.isEmpty { try? await Task.sleep(for: .milliseconds(250)) }
            if !Task.isCancelled { await read(wanted, after: LibraryListing()) }
        }
        .onChange(of: ask) { _, _ in failure = nil }
        // Another filter's or order's rows never stand under this one; a search keeps the last rows until the new ones
        // are here.
        .onChange(of: shelf) { _, _ in shown = nil }
        .onChange(of: order) { _, _ in shown = nil }
        .fullScreenCover(item: $photo) { start in
            GalleryPhotoPages(
                photos: pictures.map(\.item),
                thread: { item in pictures.first { $0.id == item.id }?.threadId ?? start.threadId },
                selected: start.id, close: { photo = nil })
        }
        .sheet(item: $file) { row in
            GalleryFileSheet(thread: row.threadId, item: row.item, close: { file = nil })
        }
    }

    private var filters: some View {
        Picker(title, selection: $shelf) {
            Text(String(localized: "All", comment: "Chat list filter: shows the whole chat list")).tag(LibraryShelf.all)
            Text(String(localized: "Media", comment: "Library filter: pictures, videos and sounds")).tag(LibraryShelf.media)
            Text(String(localized: "Links", comment: "Library filter: pages shown in a chat")).tag(LibraryShelf.links)
            Text(String(localized: "Files", comment: "Search chip and section: the files attached to the chats or made by their runs")).tag(LibraryShelf.files)
        }
        .pickerStyle(.segmented)
    }

    private var sorting: some View {
        Menu {
            Picker(String(localized: "Sort", comment: "Library: the menu of the order its rows stand in"), selection: $order) {
                Text(String(localized: "Newest first", comment: "Library: an order of its rows")).tag(LibraryOrder.newest)
                Text(String(localized: "Oldest first", comment: "Library: an order of its rows")).tag(LibraryOrder.oldest)
                Text(String(localized: "By name", comment: "Library: an order of its rows")).tag(LibraryOrder.name)
            }
        } label: {
            AppLabel(
                String(localized: "Sort", comment: "Library: the menu of the order its rows stand in"),
                systemImage: "arrow.up.arrow.down", textStyle: .body)
        }
        .accessibilityIdentifier("library.sort")
    }

    @ViewBuilder private var list: some View {
        if let shown {
            if !shown.listing.items.isEmpty {
                if shown.ask.order == .name {
                    GroupedSection(header: nil, footer: nil) { rows(shown.listing.items) }
                } else {
                    ForEach(libraryDays(shown.listing.items, calendar: .current)) { day in
                        GroupedSection(header: libraryDayTitle(day.id, now: Date(), locale: locale, calendar: .current), footer: nil) {
                            rows(day.items)
                        }
                    }
                }
            } else if shown.ask.query.isEmpty {
                EmptyState(
                    title: String(localized: "Nothing here yet", comment: "Library: a filter with nothing in it"), systemImage: "folder",
                    detail: nil, actionTitle: nil, action: {})
            } else {
                SearchEmptyState(query: shown.ask.query)
            }
        }
    }

    private func rows(_ items: [OwnerLibraryItem]) -> some View {
        ForEach(items) { row in
            LibraryRow(
                row: row,
                open: { if row.item.isPhoto { photo = row } else { file = row } },
                show: { show(row) })
        }
    }

    @ViewBuilder private var more: some View {
        if loading {
            ProgressView().padding(Space.s).frame(maxWidth: .infinity)
        } else if let shown, shown.ask == ask, failure == nil, shown.listing.nextBefore != nil {
            Button { Task { await read(shown.ask, after: shown.listing) } } label: {
                AppLabel(String(localized: "Load more", comment: "Gallery: reads another page"), systemImage: "ellipsis", textStyle: .body)
            }
            .buttonStyle(SecondaryButtonStyle())
            .frame(maxWidth: .infinity)
        }
    }

    /// Reads the page of `wanted` that follows `kept`, the first when `kept` is empty. Only the newest read lands.
    private func read(_ wanted: LibraryAsk, after kept: LibraryListing) async {
        let mine: Int = reads.begin()
        guard let api = model.settingsAPI else {
            failure = LibraryFailure(reason: .unreachable, after: kept)
            loading = false
            return
        }
        loading = true
        defer { if reads.isNewest(mine) { loading = false } }
        do throws(DaemonRequestError) {
            let page: LibraryPage = try await api.library(
                shelf: wanted.shelf, query: wanted.query, order: wanted.order, before: kept.nextBefore)
            guard reads.accepts(mine) else { return }
            var listing: LibraryListing = kept
            listing.append(page)
            shown = LibraryShown(ask: wanted, listing: listing)
            failure = nil
        } catch {
            guard reads.accepts(mine) else { return }
            let refused: Bool = (400..<500).contains(error.statusCode ?? 0)
            failure = LibraryFailure(reason: settingsFailure(error), after: refused ? LibraryListing() : kept)
        }
    }
}

/// One file of the Library: a tap opens it, ⋯ is the gallery's own menu.
private struct LibraryRow: View {
    let row: OwnerLibraryItem
    let open: () -> Void
    let show: () -> Void
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize

    var body: some View {
        HStack(spacing: 0) {
            Button(action: open) {
                HStack(spacing: Space.s) {
                    mark
                    VStack(alignment: .leading, spacing: Space.xxs) {
                        Text(verbatim: row.item.name).textRole(.body).foregroundStyle(Tone.text)
                            .lineLimit(dynamicTypeSize.isAccessibilitySize ? nil : 2).truncationMode(.middle)
                        // Cut in the middle, so that a long title never hides the size.
                        Text(verbatim: meta).textRole(.footnote).foregroundStyle(Tone.secondary)
                            .lineLimit(dynamicTypeSize.isAccessibilitySize ? nil : 1).truncationMode(.middle)
                    }
                    .multilineTextAlignment(.leading)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    if row.pinned {
                        Image(systemName: "bookmark.fill").font(.footnote).foregroundStyle(Tone.secondary)
                    }
                }
                .padding(.leading, Space.groupedGutter)
                .padding(.vertical, Space.xs)
                .frame(minHeight: Metric.hit)
                .contentShape(Rectangle())
            }
            .buttonStyle(RowPressStyle())
            .accessibilityLabel(spoken)
            .accessibilityIdentifier("library.row")
            GalleryFileActions(thread: row.threadId, item: row.item, show: show)
                .padding(.trailing, Space.xxs)
        }
    }

    private var mark: some View {
        Group {
            if row.item.isPhoto {
                GalleryPicture(transfer: row.item.thumbnailURL.map(GalleryTransfer.address), name: row.item.name, thumb: true)
            } else {
                Symbol(name: libraryKind(row).symbol, context: .row).foregroundStyle(Tone.secondary)
            }
        }
        .frame(width: Metric.hit, height: Metric.hit)
        .accessibilityHidden(true)
    }

    private var meta: String {
        [row.threadTitle, Int64(row.item.size).formatted(.byteCount(style: .file))].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    private var spoken: String {
        let saved: String? = row.pinned ? String(localized: "Pinned", comment: "Library: VoiceOver on a saved file that is pinned") : nil
        return [row.item.name, libraryKind(row).words, row.threadTitle, saved].compactMap { $0 }.filter { !$0.isEmpty }
            .joined(separator: ", ")
    }
}
