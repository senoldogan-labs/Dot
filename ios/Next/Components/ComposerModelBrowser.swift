import SwiftUI

enum ComposerModelLane: Hashable {
    case all, recent, favourites, free
    case provider(String)

    var filter: ModelFilter {
        switch self {
        case .favourites: .favourites
        case .free: .free
        default: .all
        }
    }
}

/// The composer browses one route at a time on one panel (item 3568): the favourites star and one brand-coloured mark
/// per provider down a rail, a hairline, then the lane's models on the sheet's own ground, headed by the lane's name.
/// A new search starts across routes. The stars are never chat choices. The row is told whether its route is worth a
/// second line: in a provider's own lane the header already names it.
struct ComposerModelBrowser<Row: View>: View {
    let available: [ModelGroup]
    let matches: [ModelGroup]
    let recent: [ModelRow]
    let chosenRef: String?
    let query: String
    @Binding var lane: ComposerModelLane?
    @ViewBuilder let row: (ModelRow, String, Bool) -> Row

    private var active: ComposerModelLane {
        if let lane {
            if case let .provider(provider) = lane, !available.contains(where: { $0.id == provider }) { return .all }
            return lane
        }
        let current = available.first { group in group.rows.contains { $0.id == chosenRef } }
        return current.map { .provider($0.id) } ?? .all
    }

    var body: some View {
        let active = self.active
        let entries = visible(in: active)
        HStack(alignment: .top, spacing: Space.xs) {
            ScrollView {
                VStack(spacing: Space.xxs) {
                    railButton(
                        .favourites, active, String(localized: "Favourites", comment: "Chat settings filter: the starred models"),
                        "modelCatalog.favourites", active == .favourites ? Tone.text : Tone.secondary
                    ) {
                        Image(systemName: active == .favourites ? "star.fill" : "star")
                    }
                    ForEach(available) { group in
                        railButton(.provider(group.id), active, providerTitle(group.id), "modelCatalog.provider", Tone.providerMark(group.id)) {
                            Image(providerMarkAsset(group.id)).resizable().renderingMode(.template).scaledToFit()
                                .frame(width: 24, height: 24)
                        }
                    }
                }
            }
            .frame(width: Metric.hit)
            .scrollIndicators(.hidden)
            .accessibilityIdentifier("modelCatalog.rail")
            Rectangle().fill(Tone.separator).frame(width: 1).frame(maxHeight: .infinity).padding(.vertical, Space.xs)
                .accessibilityHidden(true)
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 0) {
                    if query.isEmpty { header(active) }
                    if entries.isEmpty {
                        Text(String(localized: "No model matches.", comment: "Chat settings: the search or filter left no model"))
                            .textRole(.footnote).foregroundStyle(Tone.secondary)
                            .padding(.horizontal, Space.xs + Space.s).padding(.vertical, Space.s)
                    } else {
                        ForEach(entries) { entry in row(entry.model, entry.provider, active != .provider(entry.provider)) }
                    }
                }
            }
            .frame(maxWidth: .infinity)
            .accessibilityIdentifier("modelCatalog.results")
            .id(active)
        }
        // The panel fills the sheet height the Options card and the search leave it (item 3568 slice 2);
        // the floor keeps a few rows in sight when the card is tall at a large text size.
        .frame(minHeight: 140, idealHeight: 320, maxHeight: .infinity)
        .scrollBounceBehavior(.basedOnSize)
        .onChange(of: query) { old, new in
            if old.isEmpty, !new.isEmpty, lane != .favourites, lane != .free { lane = .all }
        }
    }

    /// The lane's name over its models, scrolling with them; while a search runs the rows name their own routes.
    private func header(_ active: ComposerModelLane) -> some View {
        HStack(spacing: Space.xs) {
            switch active {
            case .favourites:
                Image(systemName: "star.fill").font(.system(size: 13)).foregroundStyle(Tone.secondary).accessibilityHidden(true)
            case .provider(let provider):
                Image(providerMarkAsset(provider)).resizable().renderingMode(.template).scaledToFit()
                    .frame(width: 15, height: 15).foregroundStyle(Tone.providerMark(provider)).accessibilityHidden(true)
            default:
                EmptyView()
            }
            Text(headerTitle(active)).textRole(.label).fontWeight(.semibold).foregroundStyle(Tone.secondary).lineLimit(1)
        }
        .padding(.horizontal, Space.xs + Space.s)
        .padding(.top, Space.s)
        .padding(.bottom, Space.xxs)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }

    private func headerTitle(_ active: ComposerModelLane) -> String {
        switch active {
        case .favourites: String(localized: "Favourites", comment: "Chat settings filter: the starred models")
        case .provider(let provider): providerTitle(provider)
        case .all: String(localized: "All models", comment: "Chat settings filter: every model")
        case .recent: String(localized: "Recently used", comment: "Model picker section: the chosen model and the ones picked last")
        case .free: String(localized: "Free", comment: "Chat settings filter: the models served at no cost")
        }
    }

    private struct Entry: Identifiable {
        let model: ModelRow
        let provider: String
        var id: String { model.id }
    }

    private func visible(in active: ComposerModelLane) -> [Entry] {
        let rows = matches.filter { group in
            if case let .provider(provider) = active { return group.id == provider }
            return true
        }.flatMap { group in group.rows.map { Entry(model: $0, provider: group.id) } }
        guard active == .recent else { return rows }
        let byRef = Dictionary(rows.map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })
        return recent.compactMap { byRef[$0.id] }
    }

    private func railButton<Mark: View>(
        _ target: ComposerModelLane, _ active: ComposerModelLane, _ label: String, _ id: String, _ colour: Color,
        @ViewBuilder mark: () -> Mark
    ) -> some View {
        Button { lane = target } label: {
            mark().foregroundStyle(colour).opacity(target == active ? 1 : 0.72)
                .frame(width: Metric.hit, height: Metric.hit)
                .background(target == active ? Tone.card : Color.clear, in: rounded(Radius.inner))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
        .accessibilityAddTraits(target == active ? .isSelected : [])
        .accessibilityIdentifier(id)
    }
}
