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

/// The composer browses one route at a time; a new search starts across routes. The stars are never chat choices.
struct ComposerModelBrowser<Row: View>: View {
    let available: [ModelGroup]
    let matches: [ModelGroup]
    let recent: [ModelRow]
    let chosenRef: String?
    let query: String
    @Binding var lane: ComposerModelLane?
    @ViewBuilder let row: (ModelRow, String) -> Row
    @ScaledMetric(relativeTo: .body) private var paneHeight: CGFloat = 240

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
                    railButton(.favourites, active, String(localized: "Favourites", comment: "Chat settings filter: the starred models"), "modelCatalog.favourites") {
                        Image(systemName: active == .favourites ? "star.fill" : "star")
                    }
                    ForEach(available) { group in
                        railButton(.provider(group.id), active, providerTitle(group.id), "modelCatalog.provider") {
                            Image(providerMarkAsset(group.id)).resizable().renderingMode(.template).scaledToFit()
                                .frame(width: 20, height: 20)
                        }
                    }
                }
            }
            .frame(width: Metric.hit)
            .scrollIndicators(.hidden)
            .accessibilityIdentifier("modelCatalog.rail")
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 0) {
                    if entries.isEmpty {
                        Text(String(localized: "No model matches.", comment: "Chat settings: the search or filter left no model"))
                            .textRole(.footnote).foregroundStyle(Tone.secondary).padding(Space.s)
                    } else {
                        ForEach(entries) { entry in row(entry.model, entry.provider) }
                    }
                }
            }
            .frame(maxWidth: .infinity)
            .background(Tone.card, in: rounded(Radius.section))
            .clipShape(rounded(Radius.section))
            .accessibilityIdentifier("modelCatalog.results")
            .id(active)
        }
        .frame(height: min(paneHeight, 340))
        .scrollBounceBehavior(.basedOnSize)
        .onChange(of: query) { old, new in
            if old.isEmpty, !new.isEmpty, lane != .favourites, lane != .free { lane = .all }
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

    private func railButton<Mark: View>(_ target: ComposerModelLane, _ active: ComposerModelLane, _ label: String, _ id: String, @ViewBuilder mark: () -> Mark) -> some View {
        Button { lane = target } label: {
            mark().foregroundStyle(target == active ? Tone.text : Tone.secondary)
                .frame(width: Metric.hit, height: Metric.hit)
                .background(target == active ? Tone.card : Color.clear, in: rounded(Radius.section))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
        .accessibilityAddTraits(target == active ? .isSelected : [])
        .accessibilityIdentifier(id)
    }
}
