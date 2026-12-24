import DotEngine
import DotLook
import SwiftUI

/// What stands at a row's trailing edge.
enum RowAccessory: Equatable, Sendable {
    case none
    case chevron
    case detail(String)
    case detailAndChevron(String)
}

/// A list row (review S4, R-a §2): 49 pt, 63 with a description, never under the 44 pt hit floor; a leading SF Symbol
/// in a 22 pt slot, the title in body ink, a description in secondary ink, a trailing detail and/or chevron. At the
/// accessibility text sizes the detail stands under the title instead of squeezing it. VoiceOver reads one label.
struct ListRow: View {
    let systemImage: String?
    let title: String
    let description: String?
    let accessory: RowAccessory
    /// Every glyph stands in one width, a wider one centred over it, so that the titles under each other start on one line (item 3967).
    @ScaledMetric(relativeTo: .body) private var iconSlot: CGFloat = Metric.iconSlot
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    @Environment(\.listDensity) private var density: ListDensity

    var body: some View {
        let row: ListRowMetrics = density.metrics
        HStack(spacing: Space.s) {
            if let systemImage {
                Symbol(name: systemImage, context: .row)
                    .foregroundStyle(Tone.text)
                    .frame(width: iconSlot)
            }
            if dynamicTypeSize.isAccessibilitySize {
                VStack(alignment: .leading, spacing: Space.xxs) {
                    texts
                    if let detail { Text(detail).textRole(.footnote).foregroundStyle(Tone.secondary) }
                }
                Spacer(minLength: 0)
            } else {
                VStack(alignment: .leading, spacing: Space.xxs) { texts }
                Spacer(minLength: Space.s)
                if let detail {
                    Text(detail).textRole(.footnote).foregroundStyle(Tone.secondary).lineLimit(1)
                        .truncationMode(.middle)
                        .tabularNumbers()
                }
            }
            if showsChevron {
                Symbol(name: "chevron.right", context: .chevron).foregroundStyle(Tone.glyph)
            }
        }
        .padding(.horizontal, Space.groupedGutter)
        .padding(.vertical, row.padding)
        .frame(minHeight: description == nil ? row.rowHeight : row.describedHeight)
        .contentShape(Rectangle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel([title, description, detail].compactMap { $0 }.joined(separator: ", "))
    }

    @ViewBuilder private var texts: some View {
        Text(title).textRole(.body).foregroundStyle(Tone.text)
        if let description {
            Text(description).textRole(.footnote).foregroundStyle(Tone.secondary)
        }
    }

    private var detail: String? {
        switch accessory {
        case .detail(let text), .detailAndChevron(let text): text
        case .none, .chevron: nil
        }
    }

    private var showsChevron: Bool {
        switch accessory {
        case .chevron, .detailAndChevron: true
        case .none, .detail: false
        }
    }
}

/// A grouped section (R-a §2): a header in secondary ink, sentence case as written (item 3617: the label role, the
/// section header's size without its uppercasing and tracking), the rows on one card step at radius 24 with NO stroke
/// and no separators (rows are told apart by their spacing), an optional footer in tertiary ink.
struct GroupedSection<Content: View>: View {
    let header: String?
    let footer: String?
    /// Whether the section offers a feature `docs/maturity.md` lists as experimental (item 2492): its header then wears
    /// the Experimental badge, as the web's section title does.
    var experimental: Bool = false
    #if DEBUG
        /// An opt-in measurement at the actual header, not at an enclosing eager section or an accessibility snapshot.
        var debugHeaderProbe: AnyView? = nil
    #endif
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            if let header {
                HStack(spacing: Space.xs) {
                    Text(header).textRole(.label).fontWeight(.medium).foregroundStyle(Tone.secondary)
                        .accessibilityAddTraits(.isHeader)
                        #if DEBUG
                            .background { debugHeaderProbe }
                        #endif
                    if experimental { ExperimentalBadge() }
                }
                .padding(.horizontal, Space.xs)
            }
            VStack(spacing: Space.xxs) { content() }
                .background(Tone.card, in: rounded(Radius.section))
                .clipShape(rounded(Radius.section))
            if let footer {
                Text(footer).textRole(.footnote).foregroundStyle(Tone.tertiary)
                    .padding(.horizontal, Space.groupedGutter)
            }
        }
    }
}

/// A row that folds its details away until tapped (item 3271): each skill of Settings › Skills. Closed by default;
/// the label is the row itself, its detail the one fact worth seeing closed. Its chevron sits inside the row, drawn by
/// `DetailFoldStyle` (item 3564).
struct DetailFold<Content: View>: View {
    let systemImage: String?
    let title: String
    let detail: String?
    /// The VoiceOver identifier of the fold's row, when its screen names it for a UI test.
    let identifier: String?
    @ViewBuilder let content: () -> Content
    @State private var open: Bool

    init(
        systemImage: String?, title: String, detail: String?, startsOpen: Bool = false, identifier: String? = nil,
        @ViewBuilder content: @escaping () -> Content
    ) {
        self.systemImage = systemImage
        self.title = title
        self.detail = detail
        self.identifier = identifier
        self.content = content
        _open = State(initialValue: startsOpen)
    }

    var body: some View {
        DisclosureGroup(isExpanded: $open) {
            content()
        } label: {
            ListRow(systemImage: systemImage, title: title, description: nil,
                    accessory: detail.map { RowAccessory.detail($0) } ?? .none)
        }
        .disclosureGroupStyle(DetailFoldStyle(identifier: identifier))
    }
}

/// The fold's chevron sits inside the row's trailing gutter (item 3564): the system's `DisclosureGroup` adds its chevron
/// after the label, outside the row's gutter, so on Settings › Skills every chevron sat on the card's right
/// edge. The row is the button; its mark is `Tone.glyph`, turning 90° when the fold opens and without the turn under
/// Reduce Motion, and VoiceOver reads its state (`Expanded` or `Collapsed`) as the app's other folds do.
struct DetailFoldStyle: DisclosureGroupStyle {
    /// The VoiceOver identifier of the fold's row, when its screen names it for a UI test.
    let identifier: String?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    /// The chevron's slot inside the row, growing with the chevron at the accessibility text sizes.
    @ScaledMetric(relativeTo: .footnote) private var chevronSlot: CGFloat = Metric.iconSlot

    init(identifier: String? = nil) {
        self.identifier = identifier
    }

    func makeBody(configuration: Configuration) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            Button {
                configuration.isExpanded.toggle()
            } label: {
                configuration.label
                    // The chevron's own slot inside the row: the row's detail ends before it, in the trailing gutter.
                    .padding(.trailing, chevronSlot)
                    .overlay(alignment: .trailing) {
                        Symbol(name: "chevron.right", context: .chevron)
                            .foregroundStyle(Tone.glyph)
                            .rotationEffect(.degrees(configuration.isExpanded ? 90 : 0))
                            .padding(.trailing, Space.groupedGutter)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .haptic(.selection, trigger: configuration.isExpanded)
            .accessibilityIdentifier(identifier ?? "")
            .accessibilityValue(
                configuration.isExpanded
                    ? String(localized: "Expanded", comment: "VoiceOver value of an open disclosure")
                    : String(localized: "Collapsed", comment: "VoiceOver value of a closed disclosure"))
            if configuration.isExpanded {
                configuration.content
                    .transition(.opacity)
            }
        }
        .animation(motionAnimation(.disclosure, reduceMotion: reduceMotion), value: configuration.isExpanded)
    }
}

/// The mark of a feature `docs/maturity.md` lists as experimental (item 2492): not yet proven by a real run of the
/// owner's own Dot. The web draws the same word beside the feature's name (`experimental.js`).
struct ExperimentalBadge: View {
    static var label: String {
        String(localized: "Experimental", comment: "Badge beside a feature not yet proven on the owner's real Mac or iPhone")
    }

    var body: some View {
        Text(Self.label)
            .textRole(.caption).fontWeight(.medium)
            // Quiet (item 3967): it says how far a feature is proven, it asks nothing of the owner as amber does.
            .foregroundStyle(Tone.secondary)
            .padding(.horizontal, Space.xs)
            .padding(.vertical, 1)
            // A capsule, as every other small label of the app, not a corner of its own.
            .background(Tone.nested, in: Capsule())
            .accessibilityLabel(String(localized: "Experimental: not yet proven, it may not work as described", comment: "VoiceOver: the Experimental badge"))
            .accessibilityIdentifier("experimental.badge")
    }
}

/// A choice in a radio list: only the ink checkmark marks the chosen row (R-a §2); VoiceOver hears "selected".
struct RadioRow: View {
    let title: String
    let description: String?
    let isSelected: Bool
    let select: () -> Void
    @Environment(\.listDensity) private var density: ListDensity

    var body: some View {
        let row: ListRowMetrics = density.metrics
        Button(action: select) {
            HStack(alignment: .center, spacing: Space.s) {
                VStack(alignment: .leading, spacing: Space.xxs) {
                    Text(title).textRole(.body).foregroundStyle(Tone.text)
                    if let description {
                        Text(description).textRole(.footnote).foregroundStyle(Tone.secondary)
                            // The check keeps its column: without this the words ran under it at the accessibility sizes.
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                Image(systemName: "checkmark").font(.system(.callout, weight: .semibold))
                    .foregroundStyle(Tone.text)
                    .opacity(isSelected ? 1 : 0)
                    .accessibilityHidden(true)
            }
            .padding(.horizontal, Space.groupedGutter)
            .padding(.vertical, row.padding)
            .frame(minHeight: description == nil ? row.rowHeight : row.describedHeight)
            .contentShape(Rectangle())
        }
        .buttonStyle(RowPressStyle())
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(isSelected ? [.isSelected] : [])
    }
}

/// A row with a system switch, tinted with the ink (no hue, D5); the description is VoiceOver's hint. A long
/// explanation stands as the footnote under the row instead (item 3618), full width in secondary ink, so the row
/// itself stays one line; VoiceOver reads the footnote after the switch. Every call site says its footnote, nil
/// where the row needs none, so a long description cannot creep back beside the switch unnoticed.
struct ToggleRow: View {
    let systemImage: String?
    let title: String
    let description: String?
    @Binding var isOn: Bool
    let footnote: String?
    var experimental: Bool = false
    @ScaledMetric(relativeTo: .body) private var iconSlot: CGFloat = Metric.iconSlot
    @Environment(\.listDensity) private var density: ListDensity

    var body: some View {
        let row: ListRowMetrics = density.metrics
        VStack(alignment: .leading, spacing: 0) {
            toggle(row)
            if let footnote {
                Text(footnote).textRole(.footnote).foregroundStyle(Tone.secondary)
                    .padding(.horizontal, Space.groupedGutter)
                    .padding(.bottom, row.padding)
            }
        }
    }

    private func toggle(_ row: ListRowMetrics) -> some View {
        Toggle(isOn: $isOn) {
            HStack(spacing: Space.s) {
                if let systemImage {
                    Symbol(name: systemImage, context: .row).foregroundStyle(Tone.text)
                        .frame(width: iconSlot)
                }
                VStack(alignment: .leading, spacing: Space.xxs) {
                    Text(title).textRole(.body).foregroundStyle(Tone.text)
                    if experimental { ExperimentalBadge() }
                    if let description {
                        Text(description).textRole(.footnote).foregroundStyle(Tone.secondary)
                    }
                }
            }
            // The row's air is inside the switch, so the whole row is its target, never under the 44 pt floor (item 2204
            // measured 43.7 with the air outside it).
            .padding(.vertical, row.padding)
        }
        .toggleStyle(InkSwitchStyle())
        .frame(minHeight: description == nil ? row.rowHeight : row.describedHeight)
        .padding(.horizontal, Space.groupedGutter)
        .accessibilityHint(description ?? "")
    }
}

/// A row's pressed look: the nested fill, no scale.
struct RowPressStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .background(configuration.isPressed ? Tone.nested : Color.clear)
    }
}

/// A navigation row inside a grouped section.
struct NavigationRow<Destination: View>: View {
    let systemImage: String?
    let title: String
    let description: String?
    let detail: String?
    @ViewBuilder let destination: () -> Destination
    @Environment(\.clearNestedPushes) private var clearPushes: Bool

    var body: some View {
        NavigationLink { destination().pushedPageChrome(clearPushes) } label: {
            ListRow(
                systemImage: systemImage, title: title, description: description,
                accessory: detail.map { RowAccessory.detailAndChevron($0) } ?? .chevron)
        }
        .buttonStyle(RowPressStyle())
    }
}

/// The switch in the ink (D5, review S3): on = the ink track with a thumb in the ground's colour, off = the nested track
/// with an ink thumb, so the thumb reads against its track in both appearances (the system thumb is white, which
/// vanishes on a light ink track in the dark look). The `Toggle` keeps its system accessibility (a switch, on/off).
struct InkSwitchStyle: ToggleStyle {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @Environment(\.isEnabled) private var isEnabled: Bool

    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: Space.s) {
            configuration.label
            Spacer(minLength: Space.s)
            Button {
                configuration.isOn.toggle()
            } label: {
                Capsule()
                    .fill(configuration.isOn ? Tone.action : Tone.nested)
                    .frame(width: 51, height: 31)
                    .overlay(alignment: configuration.isOn ? .trailing : .leading) {
                        // White on both sides, as the system's switch: a dark knob on a grey track read as on.
                        Circle()
                            .fill(configuration.isOn ? Tone.onAction : Color.white)
                            .shadow(color: .black.opacity(configuration.isOn ? 0 : 0.18), radius: 2, y: 1)
                            .frame(width: 27, height: 27)
                            .padding(2)
                    }
                    .frame(minWidth: Metric.hit, minHeight: Metric.hit)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .opacity(isEnabled ? 1 : 0.45)
            .accessibilityHidden(true)
        }
        .contentShape(Rectangle())
        .onTapGesture { configuration.isOn.toggle() }
        .haptic(.selection, trigger: configuration.isOn)
        .animation(motionAnimation(.adjust, reduceMotion: reduceMotion), value: configuration.isOn)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isToggle)
        .accessibilityValue(
            configuration.isOn
                ? String(localized: "On", comment: "VoiceOver value of a switch that is on")
                : String(localized: "Off", comment: "VoiceOver value of a switch that is off"))
        .accessibilityAction { configuration.isOn.toggle() }
    }
}

/// One choice of a `MenuPickerRow`: its value and its words.
struct MenuChoice<Value: Hashable>: Identifiable {
    let value: Value
    let title: String
    var id: Value { value }
}

/// A row whose value is one of a few named choices, as iOS Settings draws it: the title, the chosen value and ↕ on the
/// right; a tap opens the system's menu of every choice in full words with a ✓ on the chosen one, so that no choice is
/// cut however many there are (a segmented control of six cut "Extra high", the owner's report of 2026-11-27). At the
/// accessibility sizes the value stands under the title.
struct MenuPickerRow<Value: Hashable>: View {
    let title: String
    let choices: [MenuChoice<Value>]
    @Binding var selection: Value
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    @Environment(\.listDensity) private var density: ListDensity

    var body: some View {
        let row: ListRowMetrics = density.metrics
        Menu {
            Picker(title, selection: $selection) {
                ForEach(choices) { choice in Text(choice.title).tag(choice.value) }
            }
            .pickerStyle(.inline)
        } label: {
            HStack(spacing: Space.s) {
                if dynamicTypeSize.isAccessibilitySize {
                    VStack(alignment: .leading, spacing: Space.xxs) {
                        Text(title).textRole(.body).foregroundStyle(Tone.text)
                        Text(chosenTitle).textRole(.footnote).foregroundStyle(Tone.secondary)
                    }
                    Spacer(minLength: 0)
                } else {
                    Text(title).textRole(.body).foregroundStyle(Tone.text)
                    Spacer(minLength: Space.s)
                    Text(chosenTitle).textRole(.body).foregroundStyle(Tone.secondary).lineLimit(2).multilineTextAlignment(.trailing)
                }
                Symbol(name: "chevron.up.chevron.down", context: .chevron).foregroundStyle(Tone.glyph)
            }
            .padding(.horizontal, Space.groupedGutter)
            .padding(.vertical, row.padding)
            .frame(minHeight: row.rowHeight)
            .contentShape(Rectangle())
        }
        .buttonStyle(RowPressStyle())
        .accessibilityLabel(title)
        .accessibilityValue(chosenTitle)
    }

    private var chosenTitle: String { choices.first { $0.value == selection }?.title ?? "" }
}
