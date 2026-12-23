import SwiftUI

/// Settings › Appearance › one text area (item 2779): a line drawn in its font and size, the font (the ones the iPhone can
/// draw) and the size as steps over the text size above, so that it stays Dynamic Type. The web's Settings › Appearance has
/// the same three areas: the chat's answers and message box, the sidebar and the details panel.
struct TextAreaSection: View {
    let area: TextArea
    let footer: String?
    @AppStorage private var faceRaw: String
    @AppStorage private var steps: Int

    init(area: TextArea, footer: String? = nil) {
        self.area = area
        self.footer = footer
        _faceRaw = AppStorage(wrappedValue: TextFace.system.rawValue, area.faceKey)
        _steps = AppStorage(wrappedValue: 0, area.stepsKey)
    }

    var body: some View {
        GroupedSection(header: area.title, footer: footer) {
            Text(area.sample).textRole(.body).foregroundStyle(Tone.text)
                .textArea(area)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(Space.groupedGutter)
                .animation(.default, value: faceRaw)
                .accessibilityIdentifier("textArea.\(area.rawValue).preview")
            MenuPickerRow(
                title: String(localized: "Font", comment: "Appearance › text areas: the font picker"),
                choices: TextFace.allCases.map { MenuChoice(value: $0.rawValue, title: $0.title) }, selection: $faceRaw
            )
            .accessibilityIdentifier("textArea.\(area.rawValue).font")
            sizeRow
        }
    }

    private var valueLabel: String {
        steps == 0 ? String(localized: "Same as the text size", comment: "Appearance › text areas: the area is at the app's text size") : (steps > 0 ? "+" : "−") + String(abs(steps))
    }

    private var sizeRow: some View {
        let bounds: ClosedRange<Double> = Double(TextAreaSize.steps.lowerBound)...Double(TextAreaSize.steps.upperBound)
        return VStack(spacing: Space.xs) {
            HStack {
                Symbol(name: "textformat.size", context: .row).foregroundStyle(Tone.text).frame(minWidth: Metric.iconSlot)
                Text(String(localized: "Area size", comment: "Appearance › text areas: the size slider")).textRole(.body).foregroundStyle(Tone.text)
                Spacer()
                Text(valueLabel).textRole(.footnote).foregroundStyle(Tone.secondary).tabularNumbers()
            }
            HStack(spacing: Space.s) {
                Text(verbatim: "A").font(.system(size: 13)).foregroundStyle(Tone.secondary).accessibilityHidden(true)
                Slider(value: Binding(get: { Double(steps) }, set: { steps = Int($0.rounded()) }), in: bounds, step: 1)
                    .tint(Tone.text)
                    .accessibilityLabel(String(localized: "Area size", comment: "Appearance › text areas: the size slider"))
                    .accessibilityValue(valueLabel)
                    .accessibilityIdentifier("textArea.\(area.rawValue).size")
                Text(verbatim: "A").font(.system(size: 22)).foregroundStyle(Tone.secondary).accessibilityHidden(true)
            }
        }
        .padding(.horizontal, Space.groupedGutter)
        .padding(.vertical, Space.s)
    }
}
