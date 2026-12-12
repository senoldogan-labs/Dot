import Charts
import DotEngine
import SwiftUI

struct ChartCard: View {
    let chart: ShownChart

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(chart.title).font(.headline)
            Chart {
                ForEach(chart.series, id: \.name) { series in
                    ForEach(series.values.indices, id: \.self) { index in
                        let mark = chart.x[index]
                        let x = PlottableValue.value(chart.xLabel ?? "Category", caption(mark))
                        let y = PlottableValue.value(chart.yLabel ?? "Value", series.values[index])
                        let color = PlottableValue.value("Series", series.name)
                        switch chart.kind {
                        case .bar:
                            BarMark(x: x, y: y).foregroundStyle(by: color).position(by: color)
                        case .line: LineMark(x: x, y: y).foregroundStyle(by: color)
                        case .area: AreaMark(x: x, y: y).foregroundStyle(by: color)
                        case .pie: SectorMark(angle: y).foregroundStyle(by: x)
                        case .scatter:
                            if case .number(let value) = mark {
                                PointMark(x: .value("X", value), y: y).foregroundStyle(by: color)
                            }
                        }
                    }
                }
            }.frame(height: 210)
            if let unit = chart.unit { Text(unit).foregroundStyle(.secondary).font(.caption) }
        }.padding().background(.quaternary.opacity(0.5), in: .rect(cornerRadius: 12))
    }

    private func caption(_ mark: ShownChart.Mark) -> String {
        switch mark {
        case .label(let name): name
        case .number(let number): number.formatted()
        }
    }
}
