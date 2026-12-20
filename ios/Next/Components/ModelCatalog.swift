import DotEngine
import SwiftUI

/// Shared catalog rules and rows. Settings uses folding groups; the composer browses providers in a rail.
struct ModelCatalog<Options: View>: View {
    let providers: [ProviderModels]
    /// Which models the picker offers: those that call tools, or for a chat any model that chats (`RunModels`).
    let use: RunModels
    let defaultRef: String?
    let chosenRef: String?
    let query: String
    let filter: ModelFilter
    let managesHidden: Bool
    @Binding var marks: ModelMarks
    let pick: (ModelOption) -> Void
    /// Why the models or the daemon's defaults could not be read (`nil` while they are read or once they are), and how
    /// to read them again; a model pulled into the Mac's Ollama reads them again with it too.
    let problem: String?
    let retry: () -> Void
    var composerLane: Binding<ComposerModelLane?>? = nil
    @ViewBuilder let options: () -> Options
    /// The groups the owner opened or folded by hand.
    @State private var opened: Set<String> = []
    @State private var closed: Set<String> = []
    /// The provider's mark beside a model grows with the text, as an SF Symbol would.
    @ScaledMetric(relativeTo: .body) private var markSize: CGFloat = 20
    private let recent: [String] = RecentModels.read(.standard)

    var body: some View {
        let groups: [ModelGroup] = modelGroups(
            providers, use: use, marks: marks, defaultRef: defaultRef, chosenRef: chosenRef, showsHidden: managesHidden, query: query, filter: filter)
        Group {
            // Any failed read says so with a retry: the models', or the defaults' (no ✓ and no Default without them).
            if let problem {
                VStack(alignment: .leading, spacing: Space.xs) {
                    Text(String(localized: "The models could not be read: \(problem)", comment: "Model picker: the daemon's models could not be read; the argument is why"))
                        .textRole(.footnote).foregroundStyle(Tone.secondary)
                    Button(String(localized: "Try again", comment: "Under a refused message: sends it again"), action: retry)
                        .buttonStyle(SecondaryButtonStyle())
                        .accessibilityIdentifier("modelCatalog.retry")
                }
                .padding(.horizontal, Space.groupedGutter)
            } else if providers.isEmpty {
                LoadingState(message: String(localized: "Reading the models…", comment: "Chat settings: the daemon's models are being read")).frame(minHeight: 160)
            } else if groups.isEmpty, composerLane == nil {
                Text(String(localized: "No model matches.", comment: "Chat settings: the search or filter left no model"))
                    .textRole(.footnote).foregroundStyle(Tone.secondary).padding(.horizontal, Space.groupedGutter)
            }
            if let composerLane {
                if problem == nil, !providers.isEmpty {
                    let available = query.isEmpty && filter == .all ? groups : modelGroups(
                        providers, use: use, marks: marks, defaultRef: defaultRef, chosenRef: chosenRef,
                        showsHidden: managesHidden, query: "", filter: .all)
                    ComposerModelBrowser(available: available, matches: groups, recent: recentModels, chosenRef: chosenRef,
                                         query: query, lane: composerLane) { row, provider, showsRoute in
                        modelRow(row, provider: provider, showsRoute: showsRoute)
                    }
                }
                options()
            } else {
                if query.isEmpty, filter == .all, !recentModels.isEmpty {
                    InsetSection(header: String(localized: "Recently used", comment: "Model picker section: the chosen model and the ones picked last")) {
                        ForEach(recentModels) { row in modelRow(row) }
                    }
                }
                options()
                ForEach(groups) { group in providerSection(group) }
            }
            // The Ollama on the Mac, whenever its server answered: what it lacks, and its Pull (item 2203).
            if query.isEmpty, filter == .all, let section = ollamaPullSection(providers) {
                OllamaPullCard(section: section, pulled: retry)
            }
            if query.isEmpty {
                // A provider that listed nothing says why.
                ForEach(failedProviders(providers), id: \.provider) { failed in
                    Text(verbatim: providerTitle(failed.provider) + " · " + failed.why)
                        .textRole(.footnote).foregroundStyle(Tone.tertiary).padding(.horizontal, Space.groupedGutter)
                }
            }
        }
        .onChange(of: marks) { _, next in next.write(.standard) }
    }


    @ViewBuilder private func providerSection(_ group: ModelGroup) -> some View {
        let isFolded: Bool = query.isEmpty && isFoldedNow(group)
        VStack(alignment: .leading, spacing: Space.xs) {
            Button {
                if isFoldedNow(group) {
                    opened.insert(group.provider)
                    closed.remove(group.provider)
                } else {
                    closed.insert(group.provider)
                    opened.remove(group.provider)
                }
            } label: {
                HStack(spacing: Space.xs) {
                    Image(providerMarkAsset(group.provider)).resizable().renderingMode(.template).scaledToFit()
                        .frame(width: 18, height: 18).foregroundStyle(Tone.providerMark(group.provider))
                    Text(providerTitle(group.provider)).textRole(.footnote).fontWeight(.medium).foregroundStyle(Tone.secondary)
                    Spacer(minLength: Space.xs)
                    if isFolded { Text(verbatim: "\(group.rows.count)").textRole(.footnote).foregroundStyle(Tone.tertiary).tabularNumbers() }
                    Symbol(name: isFolded ? "chevron.down" : "chevron.up", context: .chevron).foregroundStyle(Tone.tertiary)
                }
                .padding(.horizontal, Space.groupedGutter)
                .frame(minHeight: Metric.hit)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityAddTraits(.isHeader)
            .accessibilityValue(
                isFolded
                    ? String(localized: "Folded, \(group.rows.count) models", comment: "VoiceOver: a folded provider group; the argument is its model count")
                    : String(localized: "Open", comment: "VoiceOver: an open provider group"))
            .accessibilityIdentifier("modelCatalog.provider")
            if !isFolded {
                InsetSection(header: nil) { ForEach(group.rows) { row in modelRow(row) } }
            }
        }
    }

    /// A group is open when the owner opened it, or holds the chosen model and was not folded by hand.
    private func isFoldedNow(_ group: ModelGroup) -> Bool {
        if opened.contains(group.provider) { return false }
        if closed.contains(group.provider) { return true }
        return !group.rows.contains { $0.option.ref == chosenRef }
    }

    private var recentModels: [ModelRow] {
        recentRows(providers, use: use, recent: recent, chosenRef: chosenRef, defaultRef: defaultRef, marks: marks, showsHidden: managesHidden, limit: 4)
    }

    /// A model offered only in chat mode must not look like a model that supports actions.
    private var chatOnlyWords: String {
        String(localized: "Chat only, no actions", comment: "Model picker: a model without tools, offered to a chat alone")
    }

    /// One row of the catalog. In the composer's panel (item 3568) it is one line — the mark in its brand colour, the
    /// name, a Default chip beside it, the tick and the star — and the chosen row alone carries a fill; a second line
    /// stands only for a route the lane's header does not already name, or a model offered to a chat alone. The
    /// Settings groups keep their card and their two-line names, with the same chip in place of a Default line.
    private func modelRow(_ row: ModelRow, provider: String? = nil, showsRoute: Bool = false) -> some View {
        let route = provider ?? providerOfModel(row.option.ref, in: providers)
        let showStar = composerLane != nil
        let routeShown: Bool = showStar && showsRoute && !route.isEmpty
        let name = showStar ? modelNameWithoutProvider(row.option.label, provider: route) : row.option.label
        let isChosen: Bool = row.option.ref == chosenRef
        let favourite: String =
            row.isFavourite
            ? String(localized: "Remove \(row.option.label) from favourites", comment: "VoiceOver: unstars a model; the argument is its name")
            : String(localized: "Add \(row.option.label) to favourites", comment: "VoiceOver: stars a model; the argument is its name")
        return HStack(spacing: Space.s) {
            Button {
                pick(row.option)
            } label: {
                HStack(spacing: Space.s) {
                    Image(providerMarkAsset(route)).resizable().renderingMode(.template).scaledToFit()
                        .frame(width: markSize, height: markSize)
                        .foregroundStyle(row.isHidden ? Tone.tertiary : (showStar ? Tone.providerMark(route) : Tone.text))
                        .frame(minWidth: Metric.iconSlot)
                        .accessibilityHidden(true)
                    // The name's column takes every point the mark, tick and star leave, with no Spacer to share
                    // the row's width against it: a Spacer beside the column is offered half the remaining width
                    // first, so a short name truncated while free room stood between chip and star.
                    VStack(alignment: .leading, spacing: Space.xxs) {
                        HStack(spacing: Space.xxs + 2) {
                            Text(name).textRole(.body)
                                .fontWeight(showStar ? (isChosen ? Font.Weight.semibold : .medium) : .regular)
                                .foregroundStyle(row.isHidden ? Tone.tertiary : Tone.text).lineLimit(showStar ? 1 : 2)
                            if row.isDefault {
                                Text(String(localized: "Default", comment: "Chat settings: the badge of the daemon's main model"))
                                    .textRole(.micro).fontWeight(.semibold).foregroundStyle(Tone.secondary).lineLimit(1)
                                    .padding(.horizontal, 6).padding(.vertical, 2)
                                    .background(Tone.nested, in: rounded(6)).fixedSize()
                            }
                            if row.isFavourite, !showStar {
                                Image(systemName: "star.fill").font(.system(.caption2)).foregroundStyle(Tone.secondary).accessibilityHidden(true)
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        if routeShown {
                            Text(verbatim: providerTitle(route)).textRole(.footnote).foregroundStyle(Tone.secondary)
                        }
                        // Offered to a chat alone (item 2204), marked as the web marks it (`ollamapull.chatOnly`).
                        if row.option.tools == false {
                            Text(chatOnlyWords).textRole(.footnote).foregroundStyle(Tone.secondary)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    Image(systemName: "checkmark").font(.system(.body, weight: .semibold)).foregroundStyle(Tone.text)
                        .opacity(isChosen ? 1 : 0).accessibilityHidden(true)
                }
                .padding(.horizontal, showStar ? Space.s : 0)
                .padding(.vertical, Space.xs)
                .frame(minHeight: routeShown || row.option.tools == false ? Metric.rowWithDescription : Metric.row)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(
                [name, row.isDefault ? String(localized: "Default", comment: "Chat settings: the badge of the daemon's main model") : nil,
                 routeShown ? providerTitle(route) : nil, row.option.tools == false ? chatOnlyWords : nil,
                 row.isFavourite ? String(localized: "Favourite", comment: "VoiceOver: a starred model") : nil].compactMap { $0 }.joined(separator: ", "))
            .accessibilityAddTraits(isChosen ? [.isSelected] : [])
            .accessibilityAction(named: favourite) { marks = marks.togglingFavourite(row.option.ref) }
            .accessibilityIdentifier("modelCatalog.model")
            .contextMenu {
                Button { marks = marks.togglingFavourite(row.option.ref) } label: { AppMenuLabel(favourite, systemImage: row.isFavourite ? "star.slash" : "star") }
                    .accessibilityIdentifier("modelCatalog.star")
            }
            if showStar, !managesHidden {
                Button { marks = marks.togglingFavourite(row.option.ref) } label: {
                    Image(systemName: row.isFavourite ? "star.fill" : "star").foregroundStyle(row.isFavourite ? Tone.text : Tone.secondary)
                        .frame(width: Metric.hit, height: Metric.row).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .fixedSize()
                .accessibilityLabel(favourite)
                .accessibilityIdentifier("modelCatalog.star")
            }
            if managesHidden {
                Button { marks = marks.togglingHidden(row.option.ref) } label: {
                    Image(systemName: row.isHidden ? "eye.slash" : "eye").font(.system(.body, weight: .regular)).foregroundStyle(Tone.secondary)
                        .frame(width: Metric.hit, height: Metric.row).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .fixedSize()
                .accessibilityLabel(
                    row.isHidden
                        ? String(localized: "Show \(row.option.label)", comment: "VoiceOver: shows a hidden model again; the argument is its name")
                        : String(localized: "Hide \(row.option.label)", comment: "VoiceOver: hides a model from the list; the argument is its name"))
            }
        }
        // The panel's rows stand on the sheet ground: the chosen one's fill is inset from the pane's edges, and every
        // row keeps the same insets so the names stay on one line down the list. The row takes the pane's whole
        // width, so the star stands at its edge and the name column above gets all the room between.
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(showStar && isChosen ? Tone.card : Color.clear, in: rounded(Radius.inner))
        .padding(.leading, showStar ? Space.xs : Space.groupedGutter)
        .padding(.trailing, showStar ? Space.xs : (managesHidden ? Space.xxs : Space.groupedGutter))
        .padding(.vertical, showStar ? Space.xxs : 0)
        .haptic(.selection, trigger: isChosen)
        .haptic(.selection, trigger: row.isFavourite)
    }
}

/// The floating search of a model picker: the filter (all, favourites, free) and "Find a model".
struct ModelSearchBar: View {
    @Binding var query: String
    enum Scope {
        case groups(Binding<ModelFilter>)
        case composer(Binding<ComposerModelLane?>)

        var filter: ModelFilter {
            switch self {
            case .groups(let binding): binding.wrappedValue
            case .composer(let binding): binding.wrappedValue?.filter ?? .all
            }
        }
    }
    let scope: Scope

    var body: some View {
        HStack(spacing: Space.xs) {
            Menu {
                switch scope {
                case let .composer(lane):
                    Button(String(localized: "All models", comment: "Chat settings filter: every model")) { lane.wrappedValue = .all }
                    Button(String(localized: "Recently used", comment: "Model picker section: the chosen model and the ones picked last")) { lane.wrappedValue = .recent }
                    Button(String(localized: "Free", comment: "Chat settings filter: the models served at no cost")) { lane.wrappedValue = .free }
                case let .groups(filter):
                    Picker(selection: filter) {
                        Text(String(localized: "All models", comment: "Chat settings filter: every model")).tag(ModelFilter.all)
                        Text(String(localized: "Favourites", comment: "Chat settings filter: the starred models")).tag(ModelFilter.favourites)
                        Text(String(localized: "Free", comment: "Chat settings filter: the models served at no cost")).tag(ModelFilter.free)
                    } label: {
                        EmptyView()
                    }
                }
            } label: {
                Image(systemName: scope.filter == .all ? "line.3.horizontal.decrease" : "line.3.horizontal.decrease.circle.fill")
                    .font(.system(.body, weight: .medium)).foregroundStyle(Tone.text)
                    .frame(width: 48, height: 48).contentShape(Circle())
            }
            .interactiveGlass(in: Circle())
            .accessibilityLabel(String(localized: "Filter the models", comment: "VoiceOver: the filter button beside the model search"))
            .accessibilityIdentifier("modelCatalog.filter")
            HStack(spacing: Space.xs) {
                Image(systemName: "magnifyingglass").foregroundStyle(Tone.secondary)
                TextField(String(localized: "Find a model", comment: "Chat settings: the search field's placeholder"), text: $query)
                    .textRole(.body).foregroundStyle(Tone.text)
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                    .accessibilityIdentifier("modelCatalog.search")
                if !query.isEmpty {
                    Button { query = "" } label: { Image(systemName: "xmark.circle.fill").foregroundStyle(Tone.tertiary) }
                        .buttonStyle(.plain)
                        .accessibilityLabel(String(localized: "Clear the search", comment: "VoiceOver: empties the model search"))
                }
            }
            .padding(.horizontal, Space.m)
            .frame(height: 48)
            .interactiveGlass(in: Capsule())
        }
        .floatingControlGroup(spacing: Space.xs)
        .padding(.horizontal, Space.gutter)
        .padding(.bottom, Space.xs)
    }
}

/// A section of a picker sheet, inset and grouped as iOS draws its settings (the owner's report of 2026-11-27): the rows
/// on one card, a hairline between two of them from the text's edge, the header in quiet ink over it.
struct InsetSection<Content: View>: View {
    let header: String?
    @ViewBuilder let content: () -> Content
    @Environment(\.displayScale) private var displayScale: CGFloat

    var body: some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            if let header {
                Text(header).textRole(.footnote).fontWeight(.medium).foregroundStyle(Tone.secondary)
                    .padding(.horizontal, Space.groupedGutter)
                    .accessibilityAddTraits(.isHeader)
            }
            VStack(spacing: 0) {
                Group(subviews: content()) { rows in
                    ForEach(Array(rows.enumerated()), id: \.element.id) { index, row in
                        row
                        if index < rows.count - 1 {
                            Rectangle().fill(Tone.separator).frame(height: 1 / displayScale)
                                .padding(.leading, Space.groupedGutter)
                                .accessibilityHidden(true)
                        }
                    }
                }
            }
            .background(Tone.card, in: rounded(Radius.section))
            .clipShape(rounded(Radius.section))
        }
    }
}
