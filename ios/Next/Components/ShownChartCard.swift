import Charts
import DotEngine
import DotLook
import SwiftUI

/// A chart card a run showed (`show_cards`), drawn natively with Swift Charts in Dot's chart palette, as the web's
/// `chatcardchart.js` draws it: a line, bar, area, pie or scatter of up to six series, in the app's card look (item
/// 2681) — its title a step over the conversation, the axes it names in one quiet line, the plot with the UI's tick
/// size and inks in both light and dark, and a legend of the app's type, a pie naming every slice's value and share.
/// Its plot is a fixed height at the card's width, so the lazy transcript measures it once; VoiceOver reads Swift
/// Charts' own description and audio graph.
struct ShownChartCard: View {
    let chart: ShownChart

    var body: some View {
        let points: [ChartPoint] = ChartPoint.of(chart)
        let legend: [ChartLegendEntry] = ChartLegendEntry.of(chart)
        VStack(alignment: .leading, spacing: Space.s) {
            HStack(alignment: .firstTextBaseline, spacing: Space.xs) {
                Text(chart.title)
                    .dotRole(.cardTitle).foregroundStyle(Tone.text)
                    .fixedSize(horizontal: false, vertical: true)
                ExperimentalBadge()
            }
            if let axes {
                Text(axes)
                    .dotRole(.cardMeta).foregroundStyle(Tone.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            ChartPlot(chart: chart, points: points)
                .frame(height: Self.plotHeight)
            if !legend.isEmpty {
                ChartLegend(entries: legend)
            }
        }
        .padding(Space.l)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Tone.chatCard, in: rounded(Radius.section - 4))
        .overlay(rounded(Radius.section - 4).strokeBorder(Tone.separator, lineWidth: Space.hair))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("shownChart")
    }

    static let plotHeight: CGFloat = 200

    /// The axes the run named, in the web's one quiet line: its x label, y label and unit, each when it has one.
    private var axes: String? {
        let words: [String] = [chart.xLabel, chart.yLabel, chart.unit].compactMap { $0 }
        return words.isEmpty ? nil : words.joined(separator: " · ")
    }
}

/// One value of the chart: its series (or a pie's slice) and where it stands.
struct ChartPoint: Identifiable, Equatable {
    let id: Int
    /// The legend's name: the series', or a pie slice's label.
    let group: String
    let label: String
    let position: Double?
    let value: Double

    /// The points of a chart in series order. A label repeated on a category axis is told apart by its place (" 2"); a
    /// pie's slices keep the labels as they are, as the web's legend lists them, and are coloured by their place (issue
    /// 1866: a label suffixed into another's makes one colour for two slices, though the legend gives each its own).
    static func of(_ chart: ShownChart) -> [ChartPoint] {
        let numeric: Bool = chart.x.allSatisfy { if case .number = $0 { true } else { false } }
        if chart.kind == .pie, let values: [Double] = chart.series.first?.values {
            return zip(chart.x.map(text), values).enumerated().map { index, pair in
                ChartPoint(id: index, group: pair.0, label: pair.0, position: nil, value: pair.1)
            }
        }
        let labels: [String] = distinct(chart.x.map(text))
        return chart.series.enumerated().flatMap { seriesIndex, series in
            series.values.enumerated().map { index, value in
                let position: Double? = if numeric, chart.kind != .bar, case .number(let n) = chart.x[index] { n } else { nil }
                return ChartPoint(
                    id: seriesIndex * ShownChartLimits.marks + index, group: series.name, label: labels[index], position: position,
                    value: value)
            }
        }
    }

    private static func text(_ mark: ShownChart.Mark) -> String {
        switch mark {
        case .label(let text): text
        case .number(let number): number.formatted(.number.notation(.compactName).precision(.significantDigits(1...4)))
        }
    }

    private static func distinct(_ labels: [String]) -> [String] {
        var seen: [String: Int] = [:]
        return labels.map { label in
            let count: Int = (seen[label] ?? 0) + 1
            seen[label] = count
            return count == 1 ? label : "\(label) \(count)"
        }
    }
}

/// A legend entry: a series' name, or a pie's slice with its value and share (item 2681), in the palette's order.
struct ChartLegendEntry: Identifiable, Equatable {
    let id: Int
    let name: String
    let detail: String?

    static func of(_ chart: ShownChart) -> [ChartLegendEntry] {
        guard chart.kind == .pie else {
            return chart.series.enumerated().map { index, series in
                ChartLegendEntry(id: index, name: series.name, detail: nil)
            }
        }
        let labels: [String] = ChartPoint.of(chart).map(\.group)
        let values: [Double] = chart.series.first?.values ?? []
        let total: Double = values.reduce(0, +)
        return labels.enumerated().map { index, name in
            let value: Double = index < values.count ? values[index] : 0
            let count: String = value.formatted(.number.notation(.compactName).precision(.significantDigits(1...4)))
            let share: String = (total > 0 ? value / total : 0).formatted(.percent.precision(.fractionLength(0)))
            return ChartLegendEntry(id: index, name: name, detail: "\(count) · \(share)")
        }
    }
}

/// The daemon's bound on a chart's marks (`_MAX_MARKS`), used to give every point a unique id.
enum ShownChartLimits {
    static let marks: Int = 60
}

/// The card's legend: a swatch of every series' hue from the chart palette and its name, in the app's quiet inks; a
/// pie's slice adds its value and share. It wraps into as many columns as the card holds.
private struct ChartLegend: View {
    let entries: [ChartLegendEntry]

    private let columns: [GridItem] = [GridItem(.adaptive(minimum: 118), spacing: Space.s, alignment: .leading)]

    var body: some View {
        LazyVGrid(columns: columns, alignment: .leading, spacing: Space.xs) {
            ForEach(entries) { entry in
                HStack(alignment: .top, spacing: Space.xs) {
                    RoundedRectangle(cornerRadius: 3, style: .continuous)
                        .fill(ChartPalette.color(entry.id))
                        .frame(width: 10, height: 10)
                        .padding(.top, 2)
                        .accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 0) {
                        Text(entry.name)
                            .textRole(.caption).foregroundStyle(Tone.secondary)
                            .lineLimit(2).fixedSize(horizontal: false, vertical: true)
                        if let detail = entry.detail {
                            Text(detail)
                                .textRole(.caption).foregroundStyle(Tone.tertiary)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
                .accessibilityElement(children: .combine)
            }
        }
        .accessibilityElement(children: .contain)
    }
}

private struct ChartPlot: View {
    let chart: ShownChart
    let points: [ChartPoint]
    /// The ticks' size: the UI's smallest text (`TypeRole.micro`), following the phone's text size.
    @ScaledMetric(relativeTo: .caption2) private var tick: CGFloat = TypeRole.micro.points.size

    var body: some View {
        if chart.kind == .pie {
            plotted.chartXAxis(.hidden).chartYAxis(.hidden)
        } else {
            plotted
                .chartXAxis {
                    // As many category labels as the card holds: Swift Charts drops what would overlap, so five bars keep
                    // their five names and twelve months thin out.
                    AxisMarks { _ in
                        AxisValueLabel().font(.system(size: tick)).foregroundStyle(Tone.secondary)
                    }
                }
                .chartYAxis {
                    AxisMarks(position: .leading, values: .automatic(desiredCount: 4)) { _ in
                        AxisGridLine().foregroundStyle(Tone.separator)
                        AxisValueLabel().font(.system(size: tick)).foregroundStyle(Tone.secondary)
                    }
                }
        }
    }

    private var plotted: some View {
        // A pie's slices are filled by their place below, as the legend's swatches are (issue 1866); a chart's series take
        // the palette's order here, and the legend lists them in that same order.
        let series: [String] = chart.series.map(\.name)
        return Chart(points) { point in
            mark(point)
        }
        .chartForegroundStyleScale(domain: series, range: series.indices.map(ChartPalette.color))
        .chartLegend(.hidden)
    }

    @ChartContentBuilder
    private func mark(_ point: ChartPoint) -> some ChartContent {
        let series: PlottableValue<String> = .value(
            String(localized: "Series", comment: "VoiceOver: the name of a chart's series (or a pie's slice)"), point.group)
        let value: PlottableValue<Double> = .value(
            String(localized: "Value", comment: "VoiceOver: the value of a chart's point"), point.value)
        let axis: String = chart.xLabel ?? String(localized: "Category", comment: "VoiceOver: a chart's x axis when it has no name")
        switch chart.kind {
        case .pie:
            // The slice's colour is its place in the palette, as the legend's swatch of that slice and the web's pie
            // (`color(index)`) give it (issue 1866); its label, which another slice may repeat, is for VoiceOver.
            SectorMark(angle: value, innerRadius: .ratio(0.5), angularInset: 1)
                .foregroundStyle(ChartPalette.color(point.id))
                .accessibilityLabel(Text(verbatim: point.group))
        case .bar:
            BarMark(x: .value(axis, point.label), y: value)
                .foregroundStyle(by: series)
                .position(by: series)
        case .line:
            if let position: Double = point.position {
                LineMark(x: .value(axis, position), y: value, series: series).foregroundStyle(by: series)
            } else {
                LineMark(x: .value(axis, point.label), y: value, series: series).foregroundStyle(by: series)
            }
        case .area:
            if let position: Double = point.position {
                AreaMark(x: .value(axis, position), y: value, series: series, stacking: .unstacked)
                    .foregroundStyle(by: series).opacity(0.35)
            } else {
                AreaMark(x: .value(axis, point.label), y: value, series: series, stacking: .unstacked)
                    .foregroundStyle(by: series).opacity(0.35)
            }
        case .scatter:
            PointMark(x: .value(axis, point.position ?? 0), y: value)
                .foregroundStyle(by: series)
        }
    }
}
